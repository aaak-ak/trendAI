"""
Тести дрібних виправлень:
- /ai/generate/ робить один запит до AI і зберігає повний сценарій;
- сторінка імпорту показує Skipped / Failed;
- без Tracking ID сторінка імпорту показує повідомлення, а не 500;
- лог помилки галереї містить відповідь AliExpress.

Реальних запитів до AI та AliExpress немає.
"""
from unittest import mock

import pytest
from django.contrib.auth.models import User

from ai import aliexpress_service
from ai.aliexpress_service import AliExpressConfigError, import_product_images
from ai.models import Content
from product_engine.models import Product

BUNDLE = {
    "description": "Great protector.",
    "hook": "Your watch screen deserves this.",
    "hashtags": ["#watch", "#gadgets"],
    "tiktok_script": "Line one.\nLine two.\nLine three.",
}


@pytest.fixture(autouse=True)
def _no_ssl_redirect(settings):
    settings.SECURE_SSL_REDIRECT = False


@pytest.fixture
def logged_client(client, db):
    user = User.objects.create_user(username="editor", password="pass-12345")
    client.force_login(user)
    return client


@pytest.fixture
def product(db):
    # bulk_create — без побічних ефектів save()
    return Product.objects.bulk_create([
        Product(
            title="Watch Screen Protector",
            price=3,
            aliexpress_id="5555",
            affiliate_link="https://s.click.aliexpress.com/e/_x",
            workflow_status="NEW",
        )
    ])[0]


# ---------- 1. /ai/generate/ ----------

@mock.patch("ai.views.generate_content_bundle", return_value=BUNDLE)
def test_generate_uses_single_bundle_call(bundle, logged_client, product):
    response = logged_client.post(
        "/ai/generate/", {"title": product.title}
    )

    assert response.status_code == 200
    bundle.assert_called_once_with(product.title)

    content = Content.objects.get(product=product)
    assert content.hook == BUNDLE["hook"]
    assert content.problem_solution == BUNDLE["description"]
    assert content.hashtags == "#watch #gadgets"
    # Повний сценарій, а не лише перший рядок
    assert content.tiktok_script == "Line one.\nLine two.\nLine three."
    assert content.telegram_post

    product.refresh_from_db()
    assert product.workflow_status == "READY"

    assert BUNDLE["hook"].encode() in response.content


# ---------- 2. Сторінка імпорту ----------

@mock.patch.object(aliexpress_service, "import_products", return_value={
    "found": 10, "imported": 7, "updated": 0, "skipped": 2, "failed": 1,
})
def test_import_page_shows_skipped_and_failed(_, logged_client):
    response = logged_client.post(
        "/ai/import-products/run/", {"keyword": "watch"}, follow=True
    )

    assert response.status_code == 200
    assert b"Skipped (no affiliate link): 2" in response.content
    assert b"Failed: 1" in response.content


@mock.patch.object(
    aliexpress_service,
    "import_products",
    side_effect=AliExpressConfigError("ALIEXPRESS_TRACKING_ID is not set"),
)
def test_import_page_config_error_is_shown_not_500(_, logged_client):
    response = logged_client.post(
        "/ai/import-products/run/", {"keyword": "watch"}, follow=True
    )

    assert response.status_code == 200
    assert b"ALIEXPRESS_TRACKING_ID" in response.content


# ---------- 3. Лог помилки галереї ----------

@mock.patch.object(aliexpress_service.time, "sleep")
def test_gallery_error_logs_aliexpress_response(_sleep, product, capsys):
    error_body = {
        "error_response": {
            "code": "ApiCallLimit",
            "msg": "rate limit exceeded",
        }
    }

    with mock.patch.object(
        aliexpress_service, "test_product_detail", return_value=error_body
    ):
        assert import_product_images(product) == 0

    output = capsys.readouterr().out
    assert "IMAGE IMPORT ERROR (product 5555)" in output
    assert "ApiCallLimit" in output
    assert "rate limit exceeded" in output


# ---------- 4. Повтор при ApiCallLimit ----------

RATE_LIMIT = {
    "error_response": {
        "type": "ISV",
        "code": "ApiCallLimit",
        "msg": "Api access frequency exceeds the limit.",
    }
}

OTHER_ERROR = {
    "error_response": {"code": "InvalidParameter", "msg": "bad id"}
}

GALLERY_OK = {
    "aliexpress_affiliate_productdetail_get_response": {
        "resp_result": {
            "result": {
                "products": {
                    "product": [{
                        "product_small_image_urls": {
                            "string": [
                                "https://img.example.com/1.jpg",
                                "https://img.example.com/2.jpg",
                            ]
                        }
                    }]
                }
            }
        }
    }
}


@mock.patch.object(aliexpress_service.time, "sleep")
def test_gallery_retries_after_rate_limit(sleep, product):
    with mock.patch.object(
        aliexpress_service,
        "test_product_detail",
        side_effect=[RATE_LIMIT, GALLERY_OK],
    ) as detail:
        assert import_product_images(product) == 2

    assert detail.call_count == 2
    sleep.assert_called_once_with(aliexpress_service.GALLERY_RETRY_DELAY)
    assert product.images.count() == 2


@mock.patch.object(aliexpress_service.time, "sleep")
def test_gallery_gives_up_after_max_retries(sleep, product):
    with mock.patch.object(
        aliexpress_service, "test_product_detail", return_value=RATE_LIMIT
    ) as detail:
        assert import_product_images(product) == 0

    # 1 запит + GALLERY_RETRY_ATTEMPTS повторів
    assert detail.call_count == 1 + aliexpress_service.GALLERY_RETRY_ATTEMPTS
    assert sleep.call_count == aliexpress_service.GALLERY_RETRY_ATTEMPTS


@mock.patch.object(aliexpress_service.time, "sleep")
def test_gallery_no_retry_for_other_errors(sleep, product):
    with mock.patch.object(
        aliexpress_service, "test_product_detail", return_value=OTHER_ERROR
    ) as detail:
        assert import_product_images(product) == 0

    assert detail.call_count == 1
    sleep.assert_not_called()
