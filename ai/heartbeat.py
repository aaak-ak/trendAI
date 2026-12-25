"""
Щоденний «пульс» TrendAI власнику в Telegram (Celery Beat, HEARTBEAT_HOUR).

Навіщо: збої мовчать. Без Beat нічого не запускається, з недійсним
токеном Meta Reels падають. Щоранку одне повідомлення:

- сам факт повідомлення = worker і планувальник живі
  (не прийшло — перевір worker на Railway);
- конвеєр сьогодні: виконано / впав / не запускався;
- Reels за добу: опубліковано / помилки по платформах;
- черга: скільки чекає і коли наступний;
- токен Meta: дійсний чи ні (до того, як впаде публікація).

Повідомлення ніколи не ламає задачу: помилки лише пишуться в лог.
"""
import html
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from ai import telegram
from ai.models import Job, Publication

KYIV_TZ = ZoneInfo("Europe/Kyiv")

PLATFORM_NAMES = {
    Publication.PLATFORM_INSTAGRAM: "Instagram",
    Publication.PLATFORM_FACEBOOK: "Facebook",
}


def _pipeline_line(now):
    start_of_day = now.astimezone(KYIV_TZ).replace(hour=0, minute=0, second=0, microsecond=0)

    job = (
        Job.objects.filter(kind=Job.KIND_PIPELINE, created_at__gte=start_of_day)
        .order_by("-created_at", "-id")
        .first()
    )

    if not job:
        from django.conf import settings

        if not getattr(settings, "PIPELINE_ENABLED", False):
            return "⏸ Pipeline: off (PIPELINE_ENABLED)"

        return "⚠️ Pipeline: did not run today"

    if job.status == Job.STATUS_DONE:
        result = job.result or {}
        return (
            f"✅ Pipeline: imported {result.get('imported', 0)}"
            f" · videos {result.get('videos_queued', 0)}"
            f" · Telegram {result.get('published', 0)}"
        )

    if job.status == Job.STATUS_FAILED:
        return f"❌ Pipeline failed: {html.escape((job.error or '')[:200])}"

    return "⏳ Pipeline: still running"


def _publications_lines(now):
    since = now - timedelta(hours=24)
    lines = []

    published = Publication.objects.filter(
        status=Publication.STATUS_PUBLISHED, published_at__gte=since
    )
    failed = Publication.objects.filter(
        status=Publication.STATUS_FAILED, scheduled_at__gte=since - timedelta(hours=2)
    )

    per_platform = ", ".join(
        f"{PLATFORM_NAMES.get(platform, platform)} {count}"
        for platform, count in sorted(_count_by_platform(published).items())
    )

    lines.append(
        f"🎬 Reels (24h): ✅ {published.count()}"
        + (f" ({per_platform})" if per_platform else "")
        + (f" · ❌ {failed.count()}" if failed.exists() else "")
    )

    queued = Publication.objects.filter(status=Publication.STATUS_QUEUED).order_by("scheduled_at")
    nxt = queued.first()

    if nxt:
        when = nxt.scheduled_at.astimezone(KYIV_TZ).strftime("%d.%m %H:%M")
        lines.append(
            f"🗓 Queue: {queued.count()} · next {when}"
            f" ({PLATFORM_NAMES.get(nxt.platform, nxt.platform)})"
        )
    else:
        lines.append("🗓 Queue: empty")

    return lines


def _count_by_platform(queryset):
    counts = {}
    for platform in queryset.values_list("platform", flat=True):
        counts[platform] = counts.get(platform, 0) + 1
    return counts


def _meta_line():
    from ai import meta, publishing

    if not publishing.autopublish_enabled():
        return "⏸ Autopublish: off (META_AUTOPUBLISH or platforms not configured)"

    platforms = ", ".join(
        PLATFORM_NAMES.get(p, p) for p in publishing.enabled_platforms()
    )

    try:
        name = meta.check_page_token()
    except meta.MetaError as e:
        return (
            f"❌ Meta token: {html.escape(str(e)[:200])}\n"
            "   → log in to developers.facebook.com; if it persists, regenerate the token"
        )

    return f"✅ Meta token: {html.escape(name)} · {platforms}"


def build_heartbeat(now=None):
    now = now or timezone.now()

    lines = [
        "🩺 <b>TrendAI · daily status</b>",
        "✅ Worker & scheduler: running",
        _pipeline_line(now),
        *_publications_lines(now),
        _meta_line(),
        "",
        "<i>No status tomorrow morning = check the worker on Railway.</i>",
    ]

    return "\n".join(lines)


def run_heartbeat():
    """Надсилає «пульс». → True, якщо надіслано."""
    try:
        if not telegram.admin_chat_id():
            return False

        return telegram.send_admin_message(build_heartbeat())

    except Exception as e:
        print(f"HEARTBEAT ERROR: {type(e).__name__}: {e}")
        return False
