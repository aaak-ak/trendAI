"""
Постановка фонових задач у чергу.

Views викликають лише ці функції: створюється Job, задача йде в Celery.
Без REDIS_URL Celery виконує задачу одразу (eager) — як раніше.
"""
from datetime import datetime, time

from django.utils import timezone

from ai.models import Job
from ai.tasks import run_import_job, run_pipeline_job, run_video_job


def _is_eager(task):
    return bool(task.app.conf.task_always_eager)


def _dispatch(task, job):
    # Без Redis (eager) — виконуємо напряму через apply(): навіть в eager-
    # режимі delay() звертається до брокера, а CELERY_BROKER_URL з оточення
    # Celery читає в обхід налаштувань Django.
    if _is_eager(task):
        task.apply(args=(job.pk,))
        return

    try:
        task.delay(job.pk)

    except Exception as e:
        # Черга недоступна (Redis не відповідає) — не 500, а FAILED
        job.status = Job.STATUS_FAILED
        job.error = f"Queue unavailable: {type(e).__name__}: {e}"[:2000]
        job.finished_at = timezone.now()
        job.save(update_fields=["status", "error", "finished_at"])

        print(f"JOB {job.pk} NOT QUEUED: {job.error}")

        from ai.notifications import notify_job_finished

        notify_job_finished(job)


def _user_or_none(user):
    return user if user is not None and user.is_authenticated else None


def enqueue_import(keyword, user=None):
    job = Job.objects.create(
        kind=Job.KIND_IMPORT,
        params={"keyword": keyword},
        created_by=_user_or_none(user),
    )

    _dispatch(run_import_job, job)

    return job


def enqueue_video(product, user=None):
    """
    Ставить генерацію відео в чергу.
    Повертає None, якщо для товару вже є активна задача (подвійний клік).
    """
    if Job.active().filter(kind=Job.KIND_VIDEO, product=product).exists():
        return None

    job = Job.objects.create(
        kind=Job.KIND_VIDEO,
        product=product,
        params={"product_id": product.pk},
        created_by=_user_or_none(user),
    )

    _dispatch(run_video_job, job)

    return job


def enqueue_pipeline(user=None, manual=False):
    """
    Ставить щоденний конвеєр у чергу.
    Повертає None, якщо конвеєр уже працює, або (за розкладом)
    сьогодні вже був успішний чи поточний запуск.
    Ручний запуск (manual=True) дозволений і після ранкового.
    """
    pipelines = Job.objects.filter(kind=Job.KIND_PIPELINE)

    if Job.active().filter(kind=Job.KIND_PIPELINE).exists():
        return None

    if not manual:
        today_start = timezone.make_aware(
            datetime.combine(timezone.localdate(), time.min)
        )

        if pipelines.filter(
            created_at__gte=today_start,
        ).exclude(status=Job.STATUS_FAILED).exists():
            return None

    job = Job.objects.create(
        kind=Job.KIND_PIPELINE,
        params={"manual": manual},
        created_by=_user_or_none(user),
    )

    _dispatch(run_pipeline_job, job)

    return job
