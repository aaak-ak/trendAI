"""
Тести TikTok-набору (етап 1):
- підпис для TikTok із номером товару;
- посилання Cloudinary на пряме завантаження;
- Content Hub: форма «Publish Selected» не обгортає картки;
- відео створює Video Factory (деталі — test_video_factory.py).

Реальних запитів (Cloudinary, FFmpeg, завантаження фото) немає.
"""
from unittest import mock

import pytest
from django.contrib.auth.models import User

from ai import services
from ai.models import Content, cloudinary_download_url
from product_engine.models import Product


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

def test_tiktok_caption_has_hook_number_and_hashtags(content, settings):
    settings.SITE_URL = "https://www.tendai.site"
    settings.SHORT_LINK_HOST = ""
    caption = content.tiktok_caption

    assert caption == (
        "Your wrist will thank you.\n\n"
        f"🛒 Product {content.product_id} → www.tendai.site/{content.product_id}"
        " (link in bio)\n\n"
        "#watch #gadgets"
    )


def test_tiktok_caption_without_hook_and_hashtags(product, settings):
    settings.SITE_URL = ""
    settings.SHORT_LINK_HOST = ""
    content = Content(product=product, hook="", hashtags=None)

    assert content.tiktok_caption == f"🛒 Product {product.id} — link in bio"


def test_product_number_is_never_a_hashtag(content):
    # «#253» у соцмережах стає хештегом і веде в пошук, а не до товару
    product_line = content.tiktok_caption.split("\n\n")[1]

    assert "#" not in product_line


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

    assert f"Product {content.product_id} →" in html
    assert "Copy Caption" in html


# ---------- Відео ----------

def test_create_video_uses_video_factory(product):
    # Деталі відео — у test_video_factory.py
    with mock.patch(
        "ai.video_factory.render_product_video", return_value="out.mp4"
    ) as render:
        assert services.create_video_from_gallery(product) == "out.mp4"

    render.assert_called_once_with(product)
