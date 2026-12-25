"""
Автопублікація Reels (Instagram / Facebook Page):
- клієнт Meta: кроки публікації, очікування обробки, помилки; токен
  лише в заголовку і ніколи — у тексті помилки;
- слоти: по одному Reel на платформу в годину з META_PUBLISH_HOURS;
- черга без дублікатів, лише з META_AUTOPUBLISH;
- publish_due: публікує те, чий час настав, по одному на платформу,
  повтори при помилці, сповіщення ✅ / ❌;
- задача відео ставить Reels у чергу; Content Hub показує статус.

Реальних запитів до Meta і Telegram немає.
"""
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
import requests
from django.contrib.auth.models import User

from ai import meta, publishing
from ai.models import Content, Job, Publication, Video
from product_engine.models import Product

KYIV = ZoneInfo("Europe/Kyiv")
TOKEN = "SECRET-PAGE-TOKEN"
VIDEO_URL = "https://res.cloudinary.com/demo/video/upload/videos/p.mp4"
MORNING = datetime(2026, 12, 21, 10, 30, tzinfo=KYIV)


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.META_AUTOPUBLISH = True
    settings.META_GRAPH_VERSION = "v24.0"
    settings.META_PAGE_ACCESS_TOKEN = TOKEN
    settings.META_PAGE_ID = "111"
    settings.META_IG_USER_ID = "222"
    settings.META_PUBLISH_HOURS = [9, 12, 15, 18, 21]
    settings.META_MAX_HASHTAGS = 5


@pytest.fixture
def video_url():
    # Підміняємо лише адресу файлу в сховищі (Cloudinary), а не саме поле —
    # тоді відео зберігаються в базу як зазвичай
    storage = Video._meta.get_field("video_file").storage

    with mock.patch.object(storage, "url", return_value=VIDEO_URL):
        yield VIDEO_URL


def make_video(title="Lamp"):
    product = Product.objects.bulk_create([Product(title=title, price=5)])[0]
    video = Video.objects.create(product=product, status="READY")
    Video.objects.filter(pk=video.pk).update(video_file="videos/p.mp4")
    return Video.objects.get(pk=video.pk)


def response(data, status=200):
    return mock.Mock(status_code=status, json=mock.Mock(return_value=data))


# ---------- Клієнт Meta ----------

def test_instagram_reel_flow():
    replies = [
        response({"id": "c1"}),
        response({"status_code": "IN_PROGRESS"}),
        response({"status_code": "FINISHED"}),
        response({"id": "m1"}),
        response({"permalink": "https://www.instagram.com/reel/abc/"}),
    ]

    with mock.patch.object(meta.requests, "request", side_effect=replies) as request:
        result = meta.publish_instagram_reel(VIDEO_URL, "Caption", poll_interval=0)

    assert result == ("m1", "https://www.instagram.com/reel/abc/")

    create = request.call_args_list[0]
    assert create.args == ("POST", "https://graph.facebook.com/v24.0/222/media")
    assert create.kwargs["data"]["media_type"] == "REELS"
    assert create.kwargs["data"]["video_url"] == VIDEO_URL

    publish = request.call_args_list[3]
    assert publish.args[1].endswith("/222/media_publish")
    assert publish.kwargs["data"] == {"creation_id": "c1"}

    # Токен лише в заголовку, ніколи в адресі чи параметрах
    for call in request.call_args_list:
        assert call.kwargs["headers"]["Authorization"] == f"OAuth {TOKEN}"
        assert TOKEN not in call.args[1]
        assert TOKEN not in str(call.kwargs.get("params"))
        assert TOKEN not in str(call.kwargs.get("data"))


def test_instagram_processing_error():
    replies = [response({"id": "c1"}), response({"status_code": "ERROR", "status": "bad"})]

    with mock.patch.object(meta.requests, "request", side_effect=replies):
        with pytest.raises(meta.MetaError, match="ERROR"):
            meta.publish_instagram_reel(VIDEO_URL, "c", poll_interval=0)


def test_instagram_processing_timeout():
    replies = [response({"id": "c1"}), response({"status_code": "IN_PROGRESS"})]

    with mock.patch.object(meta.requests, "request", side_effect=replies):
        with pytest.raises(meta.MetaError, match="timeout"):
            meta.publish_instagram_reel(VIDEO_URL, "c", poll_interval=0, timeout=0)


def test_facebook_reel_flow():
    upload_url = "https://rupload.facebook.com/video-upload/v24.0/v1"
    replies = [
        response({"video_id": "v1", "upload_url": upload_url}),
        response({"success": True}),
        response({"success": True}),
    ]

    with mock.patch.object(meta.requests, "request", side_effect=replies) as request:
        result = meta.publish_facebook_reel(VIDEO_URL, "Caption")

    assert result == ("v1", "https://www.facebook.com/reel/v1")

    start, upload, finish = request.call_args_list
    assert start.kwargs["data"] == {"upload_phase": "start"}
    assert upload.args == ("POST", upload_url)
    assert upload.kwargs["headers"]["file_url"] == VIDEO_URL
    assert finish.kwargs["data"]["upload_phase"] == "finish"
    assert finish.kwargs["data"]["video_state"] == "PUBLISHED"
    assert finish.kwargs["data"]["description"] == "Caption"


def test_api_error_message_without_token():
    error = {"error": {"message": "Invalid OAuth access token", "code": 190}}

    with mock.patch.object(
        meta.requests, "request", return_value=response(error, status=400)
    ):
        with pytest.raises(meta.MetaError) as raised:
            meta.publish_facebook_reel(VIDEO_URL, "c")

    assert "Invalid OAuth access token" in str(raised.value)
    assert "code 190" in str(raised.value)
    assert TOKEN not in str(raised.value)


def test_network_error_hides_details():
    failure = requests.ConnectionError(f"https://graph.facebook.com/?access_token={TOKEN}")

    with mock.patch.object(meta.requests, "request", side_effect=failure):
        with pytest.raises(meta.MetaError) as raised:
            meta.publish_facebook_reel(VIDEO_URL, "c")

    assert str(raised.value) == "facebook start: Network error: ConnectionError"


@pytest.mark.parametrize("failed_call, step", [(0, "start"), (1, "upload"), (2, "finish")])
def test_facebook_error_names_step(failed_call, step):
    denied = response(
        {"error": {"message": "Subject does not have permission", "code": 200}}, status=403
    )
    replies = [
        response({"video_id": "v1", "upload_url": "https://rupload.facebook.com/x"}),
        response({"success": True}),
        response({"success": True}),
    ]
    replies[failed_call] = denied

    with mock.patch.object(meta.requests, "request", side_effect=replies):
        with pytest.raises(meta.MetaError) as raised:
            meta.publish_facebook_reel(VIDEO_URL, "c")

    assert str(raised.value).startswith(f"facebook {step}: HTTP 403")
    assert TOKEN not in str(raised.value)


def test_missing_token(settings):
    settings.META_PAGE_ACCESS_TOKEN = ""

    with pytest.raises(meta.MetaError, match="META_PAGE_ACCESS_TOKEN"):
        meta.publish_facebook_reel(VIDEO_URL, "c")


# ---------- Слоти й черга ----------

@pytest.mark.django_db
def test_next_free_slot():
    assert publishing.next_free_slot("instagram", MORNING) == datetime(
        2026, 12, 21, 12, 0, tzinfo=KYIV
    )

    late = datetime(2026, 12, 21, 22, 0, tzinfo=KYIV)
    assert publishing.next_free_slot("instagram", late) == datetime(
        2026, 12, 22, 9, 0, tzinfo=KYIV
    )


@pytest.mark.django_db
def test_queue_spreads_videos_over_slots(video_url):
    slots = []

    for index in range(5):
        created = publishing.queue_publications(make_video(f"P{index}"), now=MORNING)
        assert {p.platform for p in created} == {"instagram", "facebook"}
        slots.append(next(p for p in created if p.platform == "instagram").scheduled_at)

    hours = [slot.astimezone(KYIV).strftime("%d %H") for slot in slots]
    assert hours == ["21 12", "21 15", "21 18", "21 21", "22 09"]


@pytest.mark.django_db
def test_queue_no_duplicates(video_url):
    video = make_video()

    publishing.queue_publications(video, now=MORNING)
    assert publishing.queue_publications(video, now=MORNING) == []
    assert Publication.objects.count() == 2


@pytest.mark.django_db
def test_queue_disabled(settings, video_url):
    settings.META_AUTOPUBLISH = False

    assert publishing.queue_publications(make_video(), now=MORNING) == []


@pytest.mark.django_db
def test_queue_only_configured_platforms(settings, video_url):
    settings.META_PAGE_ID = ""

    created = publishing.queue_publications(make_video(), now=MORNING)

    assert [p.platform for p in created] == ["instagram"]


@pytest.mark.django_db
def test_reel_caption():
    product = Product.objects.bulk_create([Product(title="Lamp", price=5)])[0]
    Content.objects.create(
        product=product,
        hook="Your desk needs this",
        hashtags="#a #b #a #c #d #e #f #g",
    )

    caption = publishing.reel_caption(product)

    assert caption.startswith("Your desk needs this")
    assert f"🛒 Product {product.pk} → " in caption
    assert f"#{product.pk}" not in caption
    assert caption.endswith("#a #b #c #d #e")


# ---------- Публікація ----------

@pytest.fixture
def meta_ok():
    with mock.patch.object(
        meta, "publish_instagram_reel", return_value=("m1", "https://ig/reel/1")
    ) as instagram, mock.patch.object(
        meta, "publish_facebook_reel", return_value=("v1", "https://fb/reel/v1")
    ) as facebook, mock.patch("ai.telegram.send_admin_message") as notify:
        yield instagram, facebook, notify


@pytest.mark.django_db
def test_publish_due_publishes_both(video_url, meta_ok):
    instagram, facebook, notify = meta_ok
    video = make_video()
    publishing.queue_publications(video, now=MORNING)

    stats = publishing.publish_due(now=MORNING + timedelta(hours=2))

    assert stats == {"published": 2, "failed": 0, "retry": 0}
    instagram.assert_called_once()
    assert instagram.call_args.args[0] == VIDEO_URL
    facebook.assert_called_once()

    ig = Publication.objects.get(platform="instagram")
    assert ig.status == Publication.STATUS_PUBLISHED
    assert ig.permalink == "https://ig/reel/1"
    assert ig.published_at is not None
    assert notify.call_count == 2
    assert "✅ Reel" in notify.call_args_list[0].args[0]


@pytest.mark.django_db
def test_publish_due_waits_for_slot(video_url, meta_ok):
    instagram, facebook, _ = meta_ok
    publishing.queue_publications(make_video(), now=MORNING)

    stats = publishing.publish_due(now=MORNING)

    assert stats == {"published": 0, "failed": 0, "retry": 0}
    instagram.assert_not_called()


@pytest.mark.django_db
def test_one_reel_per_platform_per_run(settings, video_url, meta_ok):
    instagram, _, _ = meta_ok
    settings.META_PAGE_ID = ""
    publishing.queue_publications(make_video("A"), now=MORNING)
    publishing.queue_publications(make_video("B"), now=MORNING)

    # Обидва слоти вже минули (worker був вимкнений)
    publishing.publish_due(now=MORNING + timedelta(days=1))

    assert instagram.call_count == 1
    assert Publication.objects.filter(status=Publication.STATUS_QUEUED).count() == 1


@pytest.mark.django_db
def test_failure_retries_then_fails(settings, video_url):
    settings.META_PAGE_ID = ""
    publishing.queue_publications(make_video(), now=MORNING)
    now = MORNING + timedelta(hours=2)

    with mock.patch.object(
        meta, "publish_instagram_reel", side_effect=meta.MetaError("HTTP 400: bad video")
    ), mock.patch("ai.telegram.send_admin_message") as notify:
        assert publishing.publish_due(now=now)["retry"] == 1

        publication = Publication.objects.get()
        assert publication.status == Publication.STATUS_QUEUED
        assert publication.attempts == 1
        assert publication.scheduled_at == now + publishing.RETRY_DELAY
        notify.assert_not_called()

        for attempt in range(2):
            now += timedelta(hours=1)
            publishing.publish_due(now=now)

    publication.refresh_from_db()
    assert publication.status == Publication.STATUS_FAILED
    assert publication.attempts == 3
    assert "bad video" in publication.error
    assert notify.call_args.args[0].startswith("❌ Reel")


@pytest.mark.django_db
def test_publish_due_disabled(settings, video_url, meta_ok):
    instagram, _, _ = meta_ok
    publishing.queue_publications(make_video(), now=MORNING)
    settings.META_AUTOPUBLISH = False

    stats = publishing.publish_due(now=MORNING + timedelta(days=1))

    assert stats == {"published": 0, "failed": 0, "retry": 0}
    instagram.assert_not_called()


# ---------- Інтеграція ----------

@pytest.mark.django_db
def test_video_job_queues_reels(video_url):
    from ai import aliexpress_service, services
    from ai.tasks import run_video_job

    video = make_video()
    job = Job.objects.create(kind=Job.KIND_VIDEO, product=video.product)

    with mock.patch.object(services, "generate_and_save_video", return_value=video), \
         mock.patch.object(aliexpress_service, "ensure_tiktok_link", return_value=None):
        run_video_job(job.pk)

    job.refresh_from_db()
    assert job.status == Job.STATUS_DONE
    assert job.result["publish_queued"] == ["instagram", "facebook"]


def test_beat_schedule_has_publisher(settings):
    entry = settings.CELERY_BEAT_SCHEDULE["publish-due-reels"]

    assert entry["task"] == "ai.tasks.run_publish_due"


@pytest.mark.django_db
def test_content_hub_shows_publication_status(client, video_url):
    user = User.objects.create_user(username="owner", password="pass-12345")
    client.force_login(user)

    video = make_video()
    Content.objects.create(product=video.product, hook="Hook")
    publishing.queue_publications(video, now=MORNING)

    response = client.get("/ai/content-hub/")
    html = response.content.decode()

    assert response.status_code == 200
    assert "Instagram:" in html and "Facebook:" in html
    assert "🗓 21.12 12:00" in html
