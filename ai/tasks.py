"""
Фонові задачі: імпорт товарів і генерація відео.

Кожна задача працює із записом Job: QUEUED → RUNNING → DONE / FAILED.
Будь-яка помилка лише позначає Job як FAILED і не зупиняє worker.
Автоматичних повторів немає — щоб не платити двічі за запити до AI.
"""
from celery import shared_task
from django.utils import timezone

from ai.models import Job

CONFIG_ERROR_MESSAGE = (
    "AliExpress is not configured: "
    "set ALIEXPRESS_TRACKING_ID in environment variables."
)


class JobError(Exception):
    """Помилка з текстом, який можна показати користувачу."""


def _run_job(job_id, work):
    job = Job.objects.filter(pk=job_id).first()

    # Задачу вже виконано або видалено (напр. повторна доставка з черги)
    if job is None or job.status != Job.STATUS_QUEUED:
        return

    job.status = Job.STATUS_RUNNING
    job.started_at = timezone.now()
    job.save(update_fields=["status", "started_at"])

    try:
        result = work(job)

    except Exception as e:
        job.status = Job.STATUS_FAILED
        job.error = (
            str(e) if isinstance(e, JobError)
            else f"{type(e).__name__}: {e}"
        )[:2000]

        print(f"JOB {job.pk} FAILED ({job.kind}): {job.error}")

    else:
        job.status = Job.STATUS_DONE
        job.result = result

    job.finished_at = timezone.now()
    job.save(update_fields=["status", "result", "error", "finished_at"])

    # Особисте сповіщення в Telegram (помилки сповіщення не ламають задачу)
    from ai.notifications import notify_job_finished

    notify_job_finished(job)


def _import(job):
    from ai import aliexpress_service

    try:
        return aliexpress_service.import_products(job.params["keyword"])

    except aliexpress_service.AliExpressConfigError as e:
        raise JobError(CONFIG_ERROR_MESSAGE) from e


def _video(job):
    from ai import aliexpress_service, services

    video = services.generate_and_save_video(job.product)

    # Є відео для TikTok — створюємо й посилання з tracking ID TikTok
    tiktok_link = aliexpress_service.ensure_tiktok_link(job.product)

    # Автопублікація Reels: у чергу на найближчі слоти (якщо увімкнено).
    # Помилка черги не робить відео невдалим.
    queued = []
    try:
        from ai.publishing import queue_publications

        queued = [p.platform for p in queue_publications(video)]
    except Exception as e:
        print(f"PUBLISH QUEUE ERROR (product {job.product_id}): {type(e).__name__}: {e}")

    return {
        "video_id": video.pk if video else None,
        "tiktok_link": bool(tiktok_link),
        "publish_queued": queued,
    }


def _pipeline(job):
    from ai.pipeline import run_pipeline

    return run_pipeline(job)


@shared_task
def run_import_job(job_id):
    _run_job(job_id, _import)


@shared_task
def run_video_job(job_id):
    _run_job(job_id, _video)


@shared_task
def run_pipeline_job(job_id):
    _run_job(job_id, _pipeline)


@shared_task
def run_daily_pipeline():
    """
    Запускається Celery Beat за розкладом (config/settings.py).
    Нічого не робить, доки PIPELINE_ENABLED не увімкнено.
    """
    from django.conf import settings

    from ai.jobs import enqueue_pipeline

    if not settings.PIPELINE_ENABLED:
        print("DAILY PIPELINE: skipped (PIPELINE_ENABLED is not true)")
        return

    job = enqueue_pipeline(manual=False)

    if job is None:
        print("DAILY PIPELINE: skipped (already ran today or running)")


@shared_task
def run_daily_earnings_report():
    """Celery Beat щоранку: синхронізація замовлень + звіт у Telegram."""
    from ai.earnings import run_daily_report

    stats = run_daily_report()
    print(f"EARNINGS REPORT: {stats}")


@shared_task
def run_reel_insights():
    """Celery Beat щоранку: статистика Reels з Meta (ai/insights.py)."""
    from ai.insights import sync_reel_insights

    try:
        stats = sync_reel_insights()
    except Exception as e:
        print(f"REEL INSIGHTS ERROR: {type(e).__name__}: {e}")
        return

    print(f"REEL INSIGHTS: {stats}")


@shared_task
def run_publish_due():
    """Celery Beat кожні 10 хв: Reels, чий слот настав (META_AUTOPUBLISH)."""
    from ai.publishing import publish_due

    stats = publish_due()

    if any(stats.values()):
        print(f"PUBLISH DUE: {stats}")


@shared_task
def run_daily_heartbeat():
    """Celery Beat щоранку: стан системи власнику в Telegram (ai/heartbeat.py)."""
    from ai.heartbeat import run_heartbeat

    print(f"HEARTBEAT: sent={run_heartbeat()}")


@shared_task
def run_earnings_sync():
    """Кнопка «Sync now» на /ai/earnings/: лише синхронізація, без звіту."""
    from ai.earnings import sync_orders

    try:
        stats = sync_orders()
    except Exception as e:
        print(f"EARNINGS SYNC FAILED: {type(e).__name__}: {e}")
        return None

    print(f"EARNINGS SYNC: {stats}")
    return stats
