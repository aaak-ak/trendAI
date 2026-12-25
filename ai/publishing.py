"""
Автопублікація Reels за розкладом.

- queue_publications(video): після генерації відео ставить у чергу
  Instagram і Facebook, кожну — на найближчий вільний слот
  (META_PUBLISH_HOURS за Києвом; один Reel на платформу в слот).
- publish_due(): Celery Beat кожні 10 хв публікує те, чий слот настав —
  не більше одного Reel на платформу за запуск.
  Невдача — ще до MAX_ATTEMPTS спроб через RETRY_DELAY, потім FAILED.
- Один товар на платформу публікується рівно один раз.
- Власник отримує в Telegram «✅ опубліковано» або «❌ помилка».

Нічого не відбувається, доки META_AUTOPUBLISH не true.
"""
import html
import re
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError
from django.utils import timezone

from ai import meta
from ai.models import Content, Publication

KYIV_TZ = ZoneInfo("Europe/Kyiv")
MAX_ATTEMPTS = 3
RETRY_DELAY = timedelta(minutes=30)
SLOT_SEARCH_DAYS = 30
CAPTION_LIMIT = 2200

PLATFORM_NAMES = {
    Publication.PLATFORM_INSTAGRAM: "Instagram",
    Publication.PLATFORM_FACEBOOK: "Facebook",
}


# ---------- Налаштування ----------

def enabled_platforms():
    """Платформи з усіма потрібними налаштуваннями."""
    if not getattr(settings, "META_PAGE_ACCESS_TOKEN", ""):
        return []

    platforms = []

    if getattr(settings, "META_IG_USER_ID", ""):
        platforms.append(Publication.PLATFORM_INSTAGRAM)

    if getattr(settings, "META_PAGE_ID", ""):
        platforms.append(Publication.PLATFORM_FACEBOOK)

    return platforms


def autopublish_enabled():
    return bool(getattr(settings, "META_AUTOPUBLISH", False) and enabled_platforms())


# ---------- Слоти ----------

def next_free_slot(platform, now=None):
    """Найближчий слот (година з META_PUBLISH_HOURS), ще не зайнятий."""
    now = (now or timezone.now()).astimezone(KYIV_TZ)
    hours = settings.META_PUBLISH_HOURS

    taken = set(
        Publication.objects.filter(
            platform=platform,
            scheduled_at__gte=now - timedelta(hours=1),
        )
        .exclude(status=Publication.STATUS_FAILED)
        .values_list("scheduled_at", flat=True)
    )

    for day in range(SLOT_SEARCH_DAYS):
        date = now.date() + timedelta(days=day)

        for hour in hours:
            slot = datetime.combine(date, dtime(hour=hour), KYIV_TZ)

            if slot >= now and slot not in taken:
                return slot

    # Усі слоти на місяць зайняті — у кінець черги
    return now + timedelta(days=SLOT_SEARCH_DAYS)


def queue_publications(video, now=None):
    """Ставить відео в чергу на всі налаштовані платформи. → [Publication]."""
    if not autopublish_enabled() or not video or not video.video_file:
        return []

    created = []

    for platform in enabled_platforms():
        if Publication.objects.filter(
            product_id=video.product_id, platform=platform
        ).exists():
            continue

        try:
            created.append(Publication.objects.create(
                product_id=video.product_id,
                video=video,
                platform=platform,
                scheduled_at=next_free_slot(platform, now),
            ))
        except IntegrityError:
            # Паралельний виклик уже поставив цей товар у чергу
            continue

    return created


# ---------- Підпис ----------

HASHTAG = re.compile(r"#\w+", re.UNICODE)


def reel_caption(product):
    """Хук + рядок товару (без «#») + до META_MAX_HASHTAGS хештегів."""
    from product_engine.links import caption_line

    content = (
        Content.objects.filter(product=product)
        .order_by("-created_at", "-id")
        .first()
    )

    hook = (content.hook or "").strip() if content else ""
    hashtags = HASHTAG.findall(content.hashtags or "") if content else []
    hashtags = list(dict.fromkeys(hashtags))[: settings.META_MAX_HASHTAGS]

    parts = [
        hook,
        caption_line(product.pk),
        " ".join(hashtags),
    ]
    caption = "\n\n".join(part for part in parts if part)

    return caption[:CAPTION_LIMIT]


# ---------- Публікація ----------

def _publish(publication):
    video_url = publication.video.video_file.url
    caption = reel_caption(publication.product)

    if publication.platform == Publication.PLATFORM_INSTAGRAM:
        return meta.publish_instagram_reel(video_url, caption)

    if publication.platform == Publication.PLATFORM_FACEBOOK:
        return meta.publish_facebook_reel(video_url, caption)

    raise meta.MetaError(f"Unknown platform: {publication.platform}")


def publish_one(publication, now=None):
    """Публікує одну публікацію (вже взяту в роботу). → Publication."""
    now = now or timezone.now()

    try:
        external_id, permalink = _publish(publication)

    except Exception as e:
        publication.attempts += 1
        publication.error = (
            str(e) if isinstance(e, meta.MetaError) else f"{type(e).__name__}: {e}"
        )[:2000]

        if publication.attempts < MAX_ATTEMPTS:
            publication.status = Publication.STATUS_QUEUED
            publication.scheduled_at = now + RETRY_DELAY
        else:
            publication.status = Publication.STATUS_FAILED

        print(
            f"PUBLISH ERROR (#{publication.product_id} → {publication.platform}, "
            f"attempt {publication.attempts}): {publication.error}"
        )

    else:
        publication.status = Publication.STATUS_PUBLISHED
        publication.external_id = str(external_id)[:100]
        publication.permalink = (permalink or "")[:500]
        publication.published_at = now
        publication.error = ""

    publication.save()

    if publication.status in (
        Publication.STATUS_PUBLISHED, Publication.STATUS_FAILED
    ):
        notify_publication(publication)

    return publication


def publish_due(now=None):
    """Публікує все, чий слот настав. → {"published", "failed", "retry"}."""
    stats = {"published": 0, "failed": 0, "retry": 0}

    if not autopublish_enabled():
        return stats

    now = now or timezone.now()

    due = list(
        Publication.objects.filter(
            status=Publication.STATUS_QUEUED, scheduled_at__lte=now
        )
        .select_related("product", "video")
        .order_by("scheduled_at", "id")
    )

    done_platforms = set()

    for publication in due:
        # Не більше одного Reel на платформу за запуск: якщо назбиралась
        # черга (worker був вимкнений), відео виходять з інтервалом
        if publication.platform in done_platforms:
            continue

        done_platforms.add(publication.platform)

        # Беремо в роботу атомарно: два запуски не опублікують двічі
        claimed = Publication.objects.filter(
            pk=publication.pk, status=Publication.STATUS_QUEUED
        ).update(status=Publication.STATUS_PUBLISHING)

        if not claimed:
            continue

        publication.status = Publication.STATUS_PUBLISHING
        result = publish_one(publication, now=now)

        if result.status == Publication.STATUS_PUBLISHED:
            stats["published"] += 1
        elif result.status == Publication.STATUS_FAILED:
            stats["failed"] += 1
        else:
            stats["retry"] += 1

    return stats


def notify_publication(publication):
    """✅ / ❌ власнику в Telegram. Помилки сповіщення лише в лог."""
    from ai.telegram import send_admin_message

    name = PLATFORM_NAMES.get(publication.platform, publication.platform)

    if publication.status == Publication.STATUS_PUBLISHED:
        text = f"✅ Reel #{publication.product_id} опубліковано в {name}"

        if publication.permalink:
            text += f"\n{html.escape(publication.permalink)}"
    else:
        text = (
            f"❌ Reel #{publication.product_id} → {name}: не вдалося "
            f"після {publication.attempts} спроб\n"
            f"{html.escape(publication.error[:400])}"
        )

    try:
        send_admin_message(text)
    except Exception as e:
        print(f"PUBLISH NOTIFY ERROR: {type(e).__name__}: {e}")
