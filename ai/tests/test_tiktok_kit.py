"""
Тести TikTok-набору (етап 1):
- підпис для TikTok із номером товару;
- посилання Cloudinary на пряме завантаження;
- Content Hub: форма «Publish Selected» не обгортає картки;
- у відео додається напис «Product #ID - link in bio».

Реальних запитів (Cloudinary, FFmpeg, завантаження фото) немає.
"""
from unittest import mock

import pytest
from django.contrib.auth.models import User

from ai import services
from ai.models import Content, cloudinary_download_url
from product_engine.models import Product, ProductImage


@pytest.fixture(autouse=True)
def _no_ssl_redirect(settings):
    settings.SECURE_SSL_REDIRECT = False


@pytest.fixture
def product(db):
    return Product.objects.bulk_create([
        Product(
            title="Smart Watch Band",
            price=4,
            affiliate_link="https://s.click.aliexpress.com/e/_band",
            image_url="https://img.example.com/main.jpg",
            workflow_status="READY",
        )
    ])[0]


@pytest.fixture
def content(product):
    return Content.objects.create(
        product=product,
        hook="Your wrist will thank you.",
        hashtags="#watch #gadgets",
        tiktok_script="Line one.\nLine two.",
        telegram_post="Post",
    )


# ---------- Підпис для TikTok ----------

def test_tiktok_caption_has_hook_number_and_hashtags(content):
    caption = content.tiktok_caption

    assert caption == (
        "Your wrist will thank you.\n\n"
        f"🛒 Product #{content.product_id} — link in bio\n\n"
        "#watch #gadgets"
    )


def test_tiktok_caption_without_hook_and_hashtags(product):
    content = Content(product=product, hook="", hashtags=None)

    assert content.tiktok_caption == (
        f"🛒 Product #{product.id} — link in bio"
    )


# ---------- Посилання на завантаження ----------

@pytest.mark.parametrize("url, expected", [
    (
        "https://res.cloudinary.com/demo/video/upload/v1/videos/p_1.mp4",
        "https://res.cloudinary.com/demo/video/upload/fl_attachment/v1/videos/p_1.mp4",
    ),
    (
        "https://res.cloudinary.com/demo/video/upload/fl_attachment/v1/p.mp4",
        "https://res.cloudinary.com/demo/video/upload/fl_attachment/v1/p.mp4",
    ),
    ("https://example.com/video.mp4", "https://example.com/video.mp4"),
    ("", ""),
])
def test_cloudinary_download_url(url, expected):
    assert cloudinary_download_url(url) == expected


# ---------- Content Hub ----------

def test_content_hub_bulk_form_does_not_wrap_cards(client, content):
    user = User.objects.create_user(username="editor", password="pass-12345")
    client.force_login(user)

    response = client.get("/ai/content-hub/")
    html = response.content.decode()

    assert response.status_code == 200
    assert 'id="bulk-publish-form"' in html
    assert 'form="bulk-publish-form"' in html

    # Форма «Publish Selected» закривається до першої картки
    assert html.index("</form>") < html.index("Publish this product")

    assert f"Product #{content.product_id} — link in bio" in html
    assert "Copy Caption" in html


# ---------- Напис у відео ----------

def test_video_has_product_number_overlay(product, content, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # файли відео створюються у тимчасовій папці

    ProductImage.objects.create(
        product=product,
        image_url="https://img.example.com/1.jpg",
        order=0,
    )

    fake_response = mock.Mock(content=b"jpg-bytes")
    fake_response.raise_for_status.return_value = None

    with mock.patch.object(
        services.requests, "get", return_value=fake_response
    ), mock.patch.object(services.subprocess, "run") as run:
        services.create_video_from_gallery(product)

    command = run.call_args[0][0]
    video_filter = command[command.index("-vf") + 1]

    assert f"Product #{product.id} - link in bio" in video_filter
    assert "y=h-260" in video_filter
