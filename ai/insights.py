"""
Статистика Reels з Meta Graph API: перегляди, охоплення, реакції
й середній час перегляду кожного опублікованого Reels.

- Щоранку (Celery Beat, до звіту) оновлюються Reels за останні
  INSIGHTS_DAYS днів; значення — за весь час поста.
- Instagram: GET /{media-id}/insights; Facebook: GET /{video-id}/video_insights.
- Немає дозволу (instagram_manage_insights / read_insights) чи інша
  помилка — пишеться в ReelInsight.error, публікації це не зачіпає.
- Токен у тексти помилок не потрапляє (див. ai/meta.py).

Це дані платформи (platform-reported), не оцінки AI.
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Avg, Count, Sum
from django.utils import timezone

from ai.models import Publication, ReelInsight

INSTAGRAM_METRICS = [
    "views", "reach", "likes", "comments", "shares", "saved",
    "ig_reels_avg_watch_time", "ig_reels_video_view_total_time",
]

FACEBOOK_METRICS = [
    "blue_reels_play_count", "post_impressions_unique",
    "post_video_avg_time_watched", "post_video_view_time",
    "post_video_likes_by_reaction_type", "post_video_social_actions",
]

SYNC_LIMIT = 60


def _int(value):
    """Число з відповіді Meta; словник (реакції за типами) — сума."""
    if isinstance(value, dict):
        return sum(_int(v) or 0 for v in value.values())

    try:
        return max(int(float(value)), 0)
    except (TypeError, ValueError):
        return None


def _first(metrics, *names):
    for name in names:
        if metrics.get(name) is not None:
            return _int(metrics[name])
    return None


def instagram_fields(metrics):
    return {
        "views": _first(metrics, "views", "plays"),
        "reach": _first(metrics, "reach"),
        "likes": _first(metrics, "likes"),
        "comments": _first(metrics, "comments"),
        "shares": _first(metrics, "shares"),
        "saves": _first(metrics, "saved"),
        "avg_watch_ms": _first(metrics, "ig_reels_avg_watch_time"),
        "total_watch_ms": _first(metrics, "ig_reels_video_view_total_time"),
    }


def facebook_fields(metrics):
    actions = metrics.get("post_video_social_actions")
    actions = actions if isinstance(actions, dict) else {}
    actions = {str(k).lower(): v for k, v in actions.items()}

    return {
        "views": _first(metrics, "blue_reels_play_count", "fb_reels_total_plays"),
        "reach": _first(metrics, "post_impressions_unique"),
        "likes": _first(metrics, "post_video_likes_by_reaction_type"),
        "comments": _int(actions.get("comment")),
        "shares": _int(actions.get("share")),
        "saves": None,
        "avg_watch_ms": _first(metrics, "post_video_avg_time_watched"),
        "total_watch_ms": _first(metrics, "post_video_view_time"),
    }


def fetch_publication_insight(publication):
    """Поля ReelInsight для публікації. Помилка — MetaError."""
    from ai.meta import fetch_metrics

    if publication.platform == Publication.PLATFORM_INSTAGRAM:
        metrics = fetch_metrics(publication.external_id, "insights", INSTAGRAM_METRICS)
        return instagram_fields(metrics), metrics

    metrics = fetch_metrics(publication.external_id, "video_insights", FACEBOOK_METRICS)
    return facebook_fields(metrics), metrics


def publications_to_sync(now=None, days=None):
    days = days or getattr(settings, "INSIGHTS_DAYS", 30)
    since = (now or timezone.now()) - timedelta(days=days)

    return (
        Publication.objects.filter(
            status=Publication.STATUS_PUBLISHED,
            platform__in=[Publication.PLATFORM_INSTAGRAM, Publication.PLATFORM_FACEBOOK],
            published_at__gte=since,
        )
        .exclude(external_id="")
        .order_by("-published_at")[:SYNC_LIMIT]
    )


def sync_reel_insights(now=None, days=None):
    """Оновлює статистику; {"updated", "failed", "error"} (перша помилка)."""
    stats = {"updated": 0, "failed": 0, "error": ""}

    for publication in publications_to_sync(now, days):
        try:
            fields, raw = fetch_publication_insight(publication)
            ReelInsight.objects.update_or_create(
                publication=publication,
                defaults={**fields, "raw": raw, "error": ""},
            )
            stats["updated"] += 1

        except Exception as e:
            message = str(e)[:300]
            # Старі цифри лишаються — оновлюється лише текст помилки
            insight, _ = ReelInsight.objects.get_or_create(publication=publication)
            insight.error = message
            insight.save(update_fields=["error", "fetched_at"])

            stats["failed"] += 1
            stats["error"] = stats["error"] or message

    return stats


def reels_summary(days=7, now=None):
    """
    Підсумок Reels, опублікованих за days днів (для звіту):
    кількість зі статистикою, перегляди, середній час перегляду, топ.
    """
    since = (now or timezone.now()) - timedelta(days=days)
    insights = ReelInsight.objects.filter(
        publication__published_at__gte=since, error=""
    ).select_related("publication")

    totals = insights.aggregate(
        reels=Count("id"), views=Sum("views"), avg_watch=Avg("avg_watch_ms")
    )
    top = insights.exclude(views__isnull=True).order_by("-views").first()

    return {
        "reels": totals["reels"] or 0,
        "views": totals["views"] or 0,
        "avg_watch_seconds": (
            round(totals["avg_watch"] / 1000, 1) if totals["avg_watch"] else None
        ),
        "top": top,
        "errors": ReelInsight.objects.filter(
            publication__published_at__gte=since
        ).exclude(error="").count(),
        "last_error": ReelInsight.objects.filter(
            publication__published_at__gte=since
        ).exclude(error="").values_list("error", flat=True).first() or "",
    }
