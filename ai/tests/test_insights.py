"""
Статистика Reels з Meta (ai/insights.py, ai/meta.fetch_metrics):
- розбір відповіді (values / total_value), метрики IG і FB у поля;
- перейменована метрика (code 100) — запит по одній, решта працює;
- немає дозволу — помилка зберігається, старі цифри не зникають;
- беруться лише опубліковані IG/FB Reels за останні дні з external_id;
- у звіті: перегляди, середній час перегляду, топ, помилка доступу;
- токен не потрапляє в текст помилки.

Реальних запитів до Meta немає.
"""
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
import requests

from ai import earnings, insights, meta
from ai.models import Publication, ReelInsight, Video
from product_engine.models import Product

TOKEN = "EAAB-secret-page-token"
KYIV = ZoneInfo("Europe/Kyiv")
NOW = datetime(2026, 12, 21, 7, 0, tzinfo=KYIV)


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.META_GRAPH_VERSION = "v24.0"
    settings.META_PAGE_ACCESS_TOKEN = TOKEN
    settings.INSIGHTS_DAYS = 30


def response(data, status=200):
    return mock.Mock(status_code=status, json=mock.Mock(return_value=data))


def metric(name, value, total=False):
    if total:
        return {"name": name, "total_value": {"value": value}}
    return {"name": name, "values": [{"value": value}]}


IG_DATA = {"data": [
    metric("views", 1500, total=True), metric("reach", 1200),
    metric("likes", 40), metric("comments", 3), metric("shares", 5),
    metric("saved", 7), metric("ig_reels_avg_watch_time", 4200),
    metric("ig_reels_video_view_total_time", 6300000),
]}

FB_DATA = {"data": [
    metric("blue_reels_play_count", 800), metric("post_impressions_unique", 650),
    metric("post_video_avg_time_watched", 3100), metric("post_video_view_time", 2480000),
    metric("post_video_likes_by_reaction_type", {"REACTION_LIKE": 10, "REACTION_LOVE": 2}),
    metric("post_video_social_actions", {"COMMENT": 1, "SHARE": 4}),
]}

PERMISSION_ERROR = {"error": {"message": "(#10) Application does not have permission", "code": 10}}
INVALID_METRIC = {"error": {"message": "(#100) metric[0] must be one of …", "code": 100}}


def make_publication(platform, days_ago=1, external_id="123", status="PUBLISHED"):
    product = Product.objects.bulk_create([Product(title="Lamp", price=5)])[0]
    video = Video.objects.create(product=product, status="READY")
    return Publication.objects.create(
        product=product, video=video, platform=platform, status=status,
        scheduled_at=NOW, external_id=external_id,
        published_at=NOW - timedelta(days=days_ago),
    )


# ---------- Клієнт Meta ----------

def test_fetch_metrics_parses_values_and_total_value():
    with mock.patch.object(requests, "request", return_value=response(IG_DATA)) as call:
        result = meta.fetch_metrics("123", "insights", insights.INSTAGRAM_METRICS)

    assert result["views"] == 1500 and result["reach"] == 1200
    url = call.call_args.args[1]
    assert url == "https://graph.facebook.com/v24.0/123/insights"
    assert call.call_args.kwargs["params"]["metric"].startswith("views,reach")
    assert call.call_args.kwargs["headers"]["Authorization"] == f"OAuth {TOKEN}"


def test_fetch_metrics_falls_back_to_one_by_one_on_invalid_metric():
    def fake(method, url, params=None, **kwargs):
        name = params["metric"]
        if "," in name or name == "old_metric":
            return response(INVALID_METRIC, 400)
        return response({"data": [metric(name, 5)]})

    with mock.patch.object(requests, "request", side_effect=fake):
        result = meta.fetch_metrics("123", "insights", ["views", "old_metric", "reach"])

    assert result == {"views": 5, "reach": 5}


def test_fetch_metrics_permission_error_is_raised_without_token():
    with mock.patch.object(requests, "request", return_value=response(PERMISSION_ERROR, 403)):
        with pytest.raises(meta.MetaError) as error:
            meta.fetch_metrics("123", "insights", insights.INSTAGRAM_METRICS)

    assert "code 10" in str(error.value)
    assert TOKEN not in str(error.value)


# ---------- Поля ----------

def test_instagram_fields():
    fields = insights.instagram_fields(meta._parse_metrics(IG_DATA))

    assert fields == {
        "views": 1500, "reach": 1200, "likes": 40, "comments": 3, "shares": 5,
        "saves": 7, "avg_watch_ms": 4200, "total_watch_ms": 6300000,
    }


def test_instagram_old_plays_metric():
    assert insights.instagram_fields({"plays": 99})["views"] == 99


def test_facebook_fields():
    fields = insights.facebook_fields(meta._parse_metrics(FB_DATA))

    assert fields == {
        "views": 800, "reach": 650, "likes": 12, "comments": 1, "shares": 4,
        "saves": None, "avg_watch_ms": 3100, "total_watch_ms": 2480000,
    }


def test_missing_metrics_are_none():
    assert insights.instagram_fields({})["views"] is None


# ---------- Синхронізація ----------

@pytest.mark.django_db
def test_sync_updates_instagram_and_facebook():
    ig = make_publication("instagram", external_id="ig1")
    fb = make_publication("facebook", external_id="fb1")

    def fake(method, url, **kwargs):
        return response(IG_DATA if "/ig1/" in url else FB_DATA)

    with mock.patch.object(requests, "request", side_effect=fake):
        stats = insights.sync_reel_insights(now=NOW)

    assert stats == {"updated": 2, "failed": 0, "error": ""}
    assert ig.insight.views == 1500 and ig.insight.avg_watch_seconds == 4.2
    assert fb.insight.views == 800


@pytest.mark.django_db
def test_sync_skips_old_unpublished_and_without_id():
    make_publication("instagram", days_ago=45)
    make_publication("instagram", status="FAILED")
    make_publication("instagram", external_id="")
    make_publication("tiktok")

    with mock.patch.object(requests, "request") as call:
        stats = insights.sync_reel_insights(now=NOW)

    call.assert_not_called()
    assert stats["updated"] == 0


@pytest.mark.django_db
def test_sync_error_keeps_previous_numbers():
    publication = make_publication("instagram")
    ReelInsight.objects.create(publication=publication, views=500)

    with mock.patch.object(requests, "request", return_value=response(PERMISSION_ERROR, 403)):
        stats = insights.sync_reel_insights(now=NOW)

    insight = ReelInsight.objects.get()
    assert stats["failed"] == 1 and "code 10" in stats["error"]
    assert insight.views == 500
    assert "code 10" in insight.error
    assert TOKEN not in insight.error


@pytest.mark.django_db
def test_sync_success_clears_old_error():
    publication = make_publication("instagram")
    ReelInsight.objects.create(publication=publication, error="old error")

    with mock.patch.object(requests, "request", return_value=response(IG_DATA)):
        insights.sync_reel_insights(now=NOW)

    assert ReelInsight.objects.get().error == ""


# ---------- Звіт ----------

@pytest.mark.django_db
def test_report_shows_reels_summary():
    first = make_publication("instagram")
    second = make_publication("facebook")
    ReelInsight.objects.create(publication=first, views=1500, avg_watch_ms=4000)
    ReelInsight.objects.create(publication=second, views=500, avg_watch_ms=3000)

    text = earnings.build_report(now=NOW)

    assert "🎬 Reels за 7 днів: 2 · 2000 переглядів · сер. перегляд 3.5 с" in text
    assert f"Топ: #{first.product_id} (Instagram) — 1500" in text


@pytest.mark.django_db
def test_report_shows_access_error():
    publication = make_publication("instagram")
    ReelInsight.objects.create(publication=publication, error="HTTP 403: (#10) no permission")

    text = earnings.build_report(now=NOW)

    assert "⚠️ Статистика Reels недоступна для 1: HTTP 403" in text


@pytest.mark.django_db
def test_report_without_insights_has_no_reels_line():
    assert "Reels" not in earnings.build_report(now=NOW)


def test_beat_schedule_has_insights(settings):
    schedule = settings.CELERY_BEAT_SCHEDULE["daily-reel-insights"]

    assert schedule["task"] == "ai.tasks.run_reel_insights"
