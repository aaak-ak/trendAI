"""
Фонові задачі (Job + Celery):
- імпорт і відео створюють Job і завершуються DONE / FAILED;
- помилка не дає 500, текст помилки зберігається;
- повторний Generate Video, поки задача активна, не створює дубль;
- зависла задача (старша за STALE_AFTER) дубль не блокує;
- недоступна черга → Job FAILED, а не 500;
- нові сторінки лише для залогінених.

Celery у тестах працює в eager-режимі (conftest.py), без Redis.
Реальних запитів до AliExpress, Claude, FFmpeg і Cloudinary немає.
"""
from unittest import mock

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from ai import aliexpress_service, jobs, services
from ai.models import Job
from ai.tasks import run_import_job
from product_engine.models import Product

IMPORT_RESULT = {
    "found": 3, "imported": 2, "updated": 1, "skipped": 0, "failed": 0,
}


@pytest.fixture(autouse=True)
def _no_ssl_redirect(settings):
    settings.SECURE_SSL_REDIRECT = False


@pytest.fixture
def user(db):
    return User.objects.create_user(username="editor", password="pass-12345")


@pytest.fixture
def logged_client(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def product(db):
    return Product.objects.bulk_create([
        Product(
            title="Job Test Gadget",
            price=9,
            aliexpress_id="4242",
            affiliate_link="https://s.click.aliexpress.com/e/_x",
            workflow_status="READY",
        )
    ])[0]


# ---------- Імпорт ----------

@mock.patch.object(
    aliexpress_service, "import_products", return_value=IMPORT_RESULT
)
def test_import_creates_done_job(import_products, logged_client, user):
    response = logged_client.post(
        "/ai/import-products/run/", {"keyword": "lamp"}
    )

    assert response.status_code == 302
    import_products.assert_called_once_with("lamp")

    job = Job.objects.get()
    assert job.kind == Job.KIND_IMPORT
    assert job.status == Job.STATUS_DONE
    assert job.params == {"keyword": "lamp"}
    assert job.result == IMPORT_RESULT
    assert job.created_by == user
    assert job.started_at and job.finished_at


@mock.patch.object(
    aliexpress_service, "import_products", side_effect=RuntimeError("boom")
)
def test_import_failure_marks_job_failed(_, logged_client):
    response = logged_client.post(
        "/ai/import-products/run/", {"keyword": "lamp"}, follow=True
    )

    assert response.status_code == 200

    job = Job.objects.get()
    assert job.status == Job.STATUS_FAILED
    assert job.error == "RuntimeError: boom"
    assert b"RuntimeError: boom" in response.content


@mock.patch.object(aliexpress_service, "import_products")
def test_import_empty_keyword_creates_no_job(import_products, logged_client):
    response = logged_client.post(
        "/ai/import-products/run/", {"keyword": "   "}
    )

    assert response.status_code == 302
    assert not Job.objects.exists()
    import_products.assert_not_called()


@mock.patch.object(
    aliexpress_service, "import_products", return_value=IMPORT_RESULT
)
def test_task_skips_job_that_is_not_queued(import_products, db):
    job = Job.objects.create(
        kind=Job.KIND_IMPORT,
        status=Job.STATUS_DONE,
        params={"keyword": "lamp"},
    )

    # Повторна доставка задачі з черги не запускає імпорт удруге
    run_import_job(job.pk)

    import_products.assert_not_called()


# ---------- Відео ----------

@mock.patch.object(aliexpress_service, "ensure_tiktok_link", return_value="x")
@mock.patch.object(services, "generate_and_save_video", return_value=None)
def test_video_creates_done_job(generate, ensure, logged_client, product):
    response = logged_client.post(f"/ai/video/generate/{product.pk}/")

    assert response.status_code == 302

    job = Job.objects.get()
    assert job.kind == Job.KIND_VIDEO
    assert job.product == product
    assert job.status == Job.STATUS_DONE
    assert job.result == {
        "video_id": None, "tiktok_link": True, "publish_queued": [],
    }
    generate.assert_called_once_with(product)


@mock.patch.object(aliexpress_service, "ensure_tiktok_link")
@mock.patch.object(
    services, "generate_and_save_video",
    side_effect=FileNotFoundError("no gallery"),
)
def test_video_failure_marks_job_failed(_, ensure, logged_client, product):
    response = logged_client.post(f"/ai/video/generate/{product.pk}/")

    assert response.status_code == 302

    job = Job.objects.get()
    assert job.status == Job.STATUS_FAILED
    assert "no gallery" in job.error
    ensure.assert_not_called()


@pytest.fixture
def queue_mode():
    """Режим справжньої черги (з Redis): задача йде через delay()."""
    with mock.patch.object(jobs, "_is_eager", return_value=False):
        yield


def test_eager_mode_does_not_touch_broker(product, user):
    with mock.patch.object(jobs.run_video_job, "delay") as delay, \
            mock.patch.object(services, "generate_and_save_video"), \
            mock.patch.object(aliexpress_service, "ensure_tiktok_link"):
        jobs.enqueue_video(product, user)

    delay.assert_not_called()


def test_video_duplicate_is_not_queued(product, user, queue_mode):
    Job.objects.create(
        kind=Job.KIND_VIDEO, product=product, status=Job.STATUS_RUNNING
    )

    with mock.patch.object(jobs.run_video_job, "delay") as delay:
        assert jobs.enqueue_video(product, user) is None

    delay.assert_not_called()
    assert Job.objects.count() == 1


def test_stale_job_does_not_block_new_video(product, user, queue_mode):
    stale = Job.objects.create(
        kind=Job.KIND_VIDEO, product=product, status=Job.STATUS_RUNNING
    )
    Job.objects.filter(pk=stale.pk).update(
        created_at=timezone.now() - Job.STALE_AFTER * 2
    )

    with mock.patch.object(jobs.run_video_job, "delay") as delay:
        job = jobs.enqueue_video(product, user)

    assert job is not None
    delay.assert_called_once_with(job.pk)


def test_queue_unavailable_marks_job_failed(product, user, queue_mode):
    with mock.patch.object(
        jobs.run_video_job, "delay", side_effect=ConnectionError("no redis")
    ):
        job = jobs.enqueue_video(product, user)

    job.refresh_from_db()
    assert job.status == Job.STATUS_FAILED
    assert "Queue unavailable" in job.error


def test_content_hub_shows_video_in_progress(logged_client, product):
    from ai.models import Content

    Content.objects.create(product=product, hook="Hook")
    Job.objects.create(
        kind=Job.KIND_VIDEO, product=product, status=Job.STATUS_QUEUED
    )

    response = logged_client.get("/ai/content-hub/")

    assert response.status_code == 200
    assert "Video in progress" in response.content.decode()


# ---------- Доступ ----------

@pytest.mark.parametrize("url", ["/ai/jobs/", "/ai/import-products/"])
def test_job_pages_require_login(client, db, url):
    response = client.get(url)

    assert response.status_code == 302
    assert response.url.startswith("/admin/login/")


def test_job_list_shows_jobs(logged_client, product):
    Job.objects.create(
        kind=Job.KIND_VIDEO,
        product=product,
        status=Job.STATUS_FAILED,
        error="FileNotFoundError: no gallery",
    )

    response = logged_client.get("/ai/jobs/")

    assert response.status_code == 200
    assert b"no gallery" in response.content


def test_generate_video_get_not_allowed(logged_client, product):
    assert logged_client.get(
        f"/ai/video/generate/{product.pk}/"
    ).status_code == 405
    assert not Job.objects.exists()
