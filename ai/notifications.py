"""
Особисті сповіщення власнику в Telegram після кожної фонової задачі:

- відео готове → саме відео + TikTok-підпис (зберегти й викласти)
  і назва з описом для YouTube Shorts;
- конвеєр завершився → короткий підсумок;
- імпорт завершився → лічильники;
- будь-яка задача впала → помилка.

Сповіщення ніколи не ламає задачу: усі помилки лише пишуться в лог.
Без TELEGRAM_ADMIN_CHAT_ID нічого не надсилається.
"""
import html

from ai import telegram
from ai.models import Content, Job, Video
from product_engine.links import caption_line


def notify_job_finished(job):
    try:
        if not telegram.admin_chat_id():
            return

        if job.status == Job.STATUS_FAILED:
            _notify_failed(job)

        elif job.status != Job.STATUS_DONE:
            return

        elif job.kind == Job.KIND_VIDEO:
            _notify_video(job)

        elif job.kind == Job.KIND_PIPELINE:
            _notify_pipeline(job)

        elif job.kind == Job.KIND_IMPORT:
            _notify_import(job)

    except Exception as e:
        print(f"NOTIFY ERROR (job {job.pk}): {type(e).__name__}: {e}")


def _notify_failed(job):
    subject = ""

    if job.product_id:
        subject = f" · product #{job.product_id}"
    elif job.params.get("keyword"):
        subject = f" · “{job.params['keyword']}”"

    telegram.send_admin_message(
        f"❌ <b>Job #{job.pk} ({job.get_kind_display()}) failed</b>"
        f"{html.escape(subject)}\n\n"
        f"{html.escape(job.error[:500])}"
    )


def _notify_video(job):
    video_id = (job.result or {}).get("video_id")

    videos = Video.objects.filter(product_id=job.product_id, status="READY")
    video = (
        videos.filter(pk=video_id).first() if video_id
        else videos.order_by("-id").first()
    )

    if not video or not video.video_file:
        return

    content = (
        Content.objects.filter(product_id=job.product_id)
        .order_by("-created_at", "-id")
        .first()
    )

    caption = (
        content.tiktok_caption if content
        else caption_line(job.product_id)
    )

    telegram.send_admin_video(video.video_file.url, caption)

    if content:
        _notify_youtube(content)


def _notify_youtube(content):
    """Готові назва й опис для YouTube Shorts (у <code> — копіюються дотиком)."""
    telegram.send_admin_message(
        "▶️ <b>YouTube Shorts</b>\n\n"
        f"Title:\n<code>{html.escape(content.youtube_title)}</code>\n\n"
        f"Description:\n<code>{html.escape(content.youtube_description)}</code>"
    )


def _notify_pipeline(job):
    result = job.result or {}
    errors = result.get("errors") or []

    lines = [
        "🗓 <b>Daily pipeline done</b>",
        html.escape(", ".join(result.get("keywords") or [])),
        "",
        f"Imported: {result.get('imported', 0)}"
        f" · Telegram: {result.get('published', 0)}"
        f" · Videos queued: {result.get('videos_queued', 0)}"
        f" · Failed: {result.get('failed', 0)}",
    ]

    if result.get("videos_queued"):
        lines.append("Videos will arrive here as soon as they are ready 🎬")

    if errors:
        lines.append("")
        lines.append(f"⚠ Warnings: {len(errors)}")
        lines.extend(f"• {html.escape(error[:200])}" for error in errors[:5])

    telegram.send_admin_message("\n".join(lines))


def _notify_import(job):
    result = job.result or {}

    telegram.send_admin_message(
        f"📦 <b>Import done</b> · “{html.escape(job.params.get('keyword', ''))}”\n"
        f"Found {result.get('found', 0)}"
        f" · New {result.get('imported', 0)}"
        f" · Updated {result.get('updated', 0)}"
        f" · Skipped {result.get('skipped', 0)}"
        f" · Failed {result.get('failed', 0)}"
    )
