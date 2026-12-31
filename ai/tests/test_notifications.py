"""
Telegram:
- пост у канал: короткий текст-посилання замість довгого URL, HTML екранується;
- особисті сповіщення: відео + TikTok-підпис, підсумок конвеєра, помилки;
- без TELEGRAM_ADMIN_CHAT_ID нічого не надсилається;
- помилка сповіщення не ламає задачу.

Реальних запитів до Telegram немає.
"""
from unittest import mock

import pytest

from ai import notifications, telegram
from ai.models import Content, Job, Video
from product_engine.models import Product

LONG_LINK = "https://s.click.aliexpress.com/s/" + "x" * 900
VIDEO_URL = "https://res.cloudinary.com/demo/video/upload/v1/videos/p.mp4"


@pytest.fixture
def admin_chat(settings):
    settings.TELEGRAM_ADMIN_CHAT_ID = "12345"


@pytest.fixture
def post():
    with mock.patch.object(telegram, "_post") as post:
        yield post


@pytest.fixture
def product(db):
    return Product.objects.bulk_create([
        Product(
            title="Garden <Lamp> & Co",
            price=10,
            aliexpress_id="9090",
            affiliate_link=LONG_LINK,
            workflow_status="READY",
        )
    ])[0]


def sent_texts(post):
    return [call.args[1].get("text", "") for call in post.call_args_list]


# ---------- Пост у канал ----------

def test_channel_post_links_through_site(settings, product):
    settings.SITE_URL = "https://www.tendai.site"
    Content.objects.create(
        product=product, telegram_post="Nice lamp 👇👇👇\n\n\n"
    )

    message = telegram.build_product_message(product)

    assert message.startswith("Nice lamp 👇👇👇\n\n🛒 <a href=")
    assert message.endswith(">Buy on AliExpress</a>")
    # Через наш редирект — клік з каналу рахується
    assert (
        f'href="https://www.tendai.site/products/{product.pk}/buy/?src=telegram"'
        in message
    )
    assert "s.click.aliexpress.com" not in message


def test_channel_post_direct_link_when_site_url_empty(settings, product):
    settings.SITE_URL = ""

    message = telegram.build_product_message(product)

    # Запасний варіант: напряму на AliExpress, лише в атрибуті href
    assert message.count("s.click.aliexpress.com") == 1


def test_channel_post_escapes_html(product):
    message = telegram.build_product_message(product)

    assert "Garden &lt;Lamp&gt; &amp; Co" in message


def test_send_message_uses_html(monkeypatch, post):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@channel")

    telegram.send_message("<b>hi</b>")

    method, data = post.call_args.args
    assert method == "sendMessage"
    assert data == {
        "chat_id": "@channel", "text": "<b>hi</b>", "parse_mode": "HTML",
    }


def test_publish_button_uses_short_link(client, product):
    from django.contrib.auth.models import User

    user = User.objects.create_user(username="u", password="pass-12345")
    client.force_login(user)

    with mock.patch("ai.views.send_to_telegram") as send:
        client.post(f"/ai/publish/{product.pk}/", secure=True)

    message = send.call_args.args[0]
    assert "Buy on AliExpress</a>" in message


def test_view_send_error_does_not_break_page(monkeypatch, product):
    from ai.views import send_to_telegram

    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@channel")

    with mock.patch.object(
        telegram, "_post", side_effect=telegram.TelegramError("403")
    ):
        send_to_telegram("hi")  # не кидає виняток


# ---------- Особисті сповіщення ----------

def test_no_admin_chat_sends_nothing(product, post):
    job = Job.objects.create(
        kind=Job.KIND_IMPORT, status=Job.STATUS_FAILED, error="boom"
    )

    notifications.notify_job_finished(job)

    post.assert_not_called()


def test_failed_job_alert(admin_chat, product, post):
    job = Job.objects.create(
        kind=Job.KIND_VIDEO,
        product=product,
        status=Job.STATUS_FAILED,
        error="FileNotFoundError: <no gallery>",
    )

    notifications.notify_job_finished(job)

    text = sent_texts(post)[0]
    assert f"Job #{job.pk}" in text
    assert f"product #{product.pk}" in text
    assert "&lt;no gallery&gt;" in text


def test_video_job_sends_video_with_tiktok_caption(admin_chat, product, post):
    Content.objects.create(
        product=product, hook="Look at this lamp", hashtags="#lamp #home"
    )
    video = Video.objects.create(product=product, status="READY")
    Video.objects.filter(pk=video.pk).update(video_file="videos/p.mp4")

    job = Job.objects.create(
        kind=Job.KIND_VIDEO,
        product=product,
        status=Job.STATUS_DONE,
        result={"video_id": video.pk, "tiktok_link": True},
    )

    with mock.patch.object(
        Video, "video_file",
        new_callable=mock.PropertyMock,
        return_value=mock.Mock(url=VIDEO_URL),
    ):
        notifications.notify_job_finished(job)

    method, data = post.call_args_list[0].args
    assert method == "sendVideo"
    assert data["chat_id"] == "12345"
    assert data["video"] == VIDEO_URL
    assert "Look at this lamp" in data["caption"]
    assert f"Product {product.pk}" in data["caption"]
    assert "#lamp" in data["caption"]


def test_long_caption_goes_as_separate_message(admin_chat, post):
    telegram.send_admin_video(VIDEO_URL, "x" * 2000)

    calls = post.call_args_list
    assert calls[0].args[0] == "sendVideo"
    assert calls[0].args[1]["caption"] == ""
    assert calls[1].args[0] == "sendMessage"
    assert calls[1].args[1]["text"] == "x" * 2000


def test_pipeline_summary(admin_chat, db, post):
    job = Job.objects.create(
        kind=Job.KIND_PIPELINE,
        status=Job.STATUS_DONE,
        result={
            "keywords": ["kitchen gadgets", "pet supplies"],
            "candidates": 5, "imported": 5, "published": 4,
            "videos_queued": 5, "failed": 0,
            "errors": ["telegram #7: TelegramError: 403"],
        },
    )

    notifications.notify_job_finished(job)

    text = sent_texts(post)[0]
    assert "Daily pipeline done" in text
    assert "kitchen gadgets, pet supplies" in text
    assert "Imported: 5" in text
    assert "Telegram: 4" in text
    assert "Warnings: 1" in text


def test_import_summary(admin_chat, db, post):
    job = Job.objects.create(
        kind=Job.KIND_IMPORT,
        status=Job.STATUS_DONE,
        params={"keyword": "lamp"},
        result={"found": 3, "imported": 2, "updated": 1,
                "skipped": 0, "failed": 0},
    )

    notifications.notify_job_finished(job)

    assert "Import done" in sent_texts(post)[0]


def test_notification_error_does_not_break_job(admin_chat, product):
    from ai import aliexpress_service

    with mock.patch.object(
        aliexpress_service, "import_products",
        return_value={"found": 0, "imported": 0, "updated": 0,
                      "skipped": 0, "failed": 0},
    ), mock.patch.object(
        telegram, "_post", side_effect=RuntimeError("telegram down")
    ):
        from ai.jobs import enqueue_import

        job = enqueue_import("lamp")

    job.refresh_from_db()
    assert job.status == Job.STATUS_DONE


def test_finished_job_triggers_notification(admin_chat, db):
    from ai import aliexpress_service
    from ai.jobs import enqueue_import

    with mock.patch.object(
        aliexpress_service, "import_products",
        return_value={"found": 1, "imported": 1, "updated": 0,
                      "skipped": 0, "failed": 0},
    ), mock.patch.object(notifications, "notify_job_finished") as notify:
        job = enqueue_import("lamp")

    notify.assert_called_once()
    assert notify.call_args.args[0].pk == job.pk


# ---------- Прев'ю посилання в каналі ----------

@pytest.fixture
def channel(monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@channel")


@pytest.mark.django_db
def test_channel_post_preview_uses_product_page(settings, channel, post):
    import json

    settings.SITE_URL = "https://www.trendaideals.com"
    product = Product.objects.create(title="Gap Filler", price=3)

    telegram.publish_product(product)

    data = post.call_args.args[1]
    assert json.loads(data["link_preview_options"]) == {
        "url": f"https://www.trendaideals.com/{product.pk}/",
        "prefer_large_media": True,
    }
    # Кнопка, як і раніше, веде через редирект, що рахує кліки
    assert f"/products/{product.pk}/buy/?src=telegram" in data["text"]


@pytest.mark.django_db
def test_channel_post_without_site_url_has_no_preview_override(settings, channel, post):
    settings.SITE_URL = ""
    product = Product.objects.create(
        title="Gap Filler", price=3,
        affiliate_link="https://s.click.aliexpress.com/e/_x",
    )

    telegram.publish_product(product)

    assert "link_preview_options" not in post.call_args.args[1]


def test_video_job_sends_youtube_title_and_description(admin_chat, product, post, settings):
    settings.SITE_URL = "https://www.trendaideals.com"
    Content.objects.create(
        product=product, hook="Look at this lamp", hashtags="#lamp #home"
    )
    video = Video.objects.create(product=product, status="READY")
    Video.objects.filter(pk=video.pk).update(video_file="videos/p.mp4")
    job = Job.objects.create(
        kind=Job.KIND_VIDEO, product=product, status=Job.STATUS_DONE,
        result={"video_id": video.pk},
    )

    with mock.patch.object(
        Video, "video_file",
        new_callable=mock.PropertyMock,
        return_value=mock.Mock(url=VIDEO_URL),
    ):
        notifications.notify_job_finished(job)

    method, data = post.call_args_list[-1].args
    assert method == "sendMessage"
    assert "YouTube Shorts" in data["text"]
    assert "<code>Look at this lamp #shorts</code>" in data["text"]
    assert f"www.trendaideals.com/youtube/ and enter {product.pk}" in data["text"]


def test_youtube_title_fits_limit(product):
    content = Content(product=product, hook="Word " * 40)

    title = content.youtube_title

    assert len(title) <= 100
    assert title.endswith("… #shorts")
