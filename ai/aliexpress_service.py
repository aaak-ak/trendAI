import os
import re
import json
import time

from django.conf import settings
from django.db import transaction

from ai.models import Content
from product_engine.models import (
    Product,
    ProductImage
)
from ai.services import (
    generate_content_bundle,
    generate_telegram_post,
)
from iop.base import IopClient, IopRequest


ALIEXPRESS_APP_KEY = os.getenv("ALIEXPRESS_APP_KEY")
ALIEXPRESS_APP_SECRET = os.getenv("ALIEXPRESS_APP_SECRET")


class AliExpressConfigError(Exception):
    """Інтеграцію AliExpress налаштовано неповністю."""


def get_tracking_id():
    """
    Tracking ID потрібен, щоб AliExpress повертав партнерські посилання
    (promotion_link) і зараховував комісію. Без нього імпорт зупиняється,
    щоб не публікувати посилання, які не приносять доходу.
    """
    tracking_id = getattr(settings, "ALIEXPRESS_TRACKING_ID", None)

    if not tracking_id:
        raise AliExpressConfigError(
            "ALIEXPRESS_TRACKING_ID is not set. "
            "Add it to environment variables (e.g. trendai_telegram)."
        )

    return tracking_id


def get_client():
    return IopClient(
        "https://api-sg.aliexpress.com/sync",
        ALIEXPRESS_APP_KEY,
        ALIEXPRESS_APP_SECRET,
    )


def search_products(keyword, page=1, page_size=10):
    tracking_id = get_tracking_id()

    client = get_client()

    request = IopRequest("aliexpress.affiliate.product.query")

    request.add_api_param("tracking_id", tracking_id)
    request.add_api_param("keywords", keyword)
    request.add_api_param("page_no", str(page))
    request.add_api_param("page_size", str(page_size))
    request.add_api_param("target_currency", "USD")
    request.add_api_param("target_language", "EN")

    response = client.execute(request)

    data = response.body

    products = (
        data["aliexpress_affiliate_product_query_response"]
        ["resp_result"]
        ["result"]
        ["products"]
        ["product"]
    )

    result = []

    for item in products:
        result.append(
            {
                "product_id": item.get("product_id"),
                "title": item.get("product_title"),
                "price": item.get("sale_price"),
                "original_price": item.get("original_price"),
                "image": item.get("product_main_image_url"),
                "url": item.get("product_detail_url"),
                # Партнерське посилання з Tracking ID (саме воно дає комісію)
                "promotion_link": item.get("promotion_link"),
                "commission_rate": item.get("commission_rate"),
            }
        )

    return result


def generate_initial_content(product):
    """
    AI-контент для щойно імпортованого товару.
    Один запит до GPT на товар (generate_content_bundle).
    """
    try:

        bundle = generate_content_bundle(
            product.title
        )

        telegram_post = generate_telegram_post(
            product.title
        )

        Content.objects.create(
            product=product,
            hook=bundle["hook"],
            problem_solution=bundle["description"],
            cta="Click the affiliate link to learn more.",
            tiktok_script=bundle["tiktok_script"],
            telegram_post=telegram_post,
            hashtags=" ".join(bundle["hashtags"]),
        )

    except Exception as e:

        print(
            "AUTO CONTENT ERROR:",
            e
        )

        telegram_post = generate_telegram_post(
            product.title
        )

        Content.objects.create(
            product=product,
            hook=f"🔥 {product.title}",
            problem_solution=product.title,
            cta="Check it out below",
            tiktok_script=f"Review this product: {product.title}",
            telegram_post=telegram_post,
            hashtags="#gadgets #deals #trendai",
        )

    product.workflow_status = "READY"
    product.save()


def import_products(keyword, limit=10):

    products = search_products(
        keyword,
        page_size=limit
    )

    found = len(products)

    imported = 0

    updated = 0

    skipped = 0

    failed = 0

    for item in products:

        affiliate_link = item.get("promotion_link")

        # Без партнерського посилання товар не приносить комісії
        if not affiliate_link:

            skipped += 1

            print(
                f"SKIPPED {item.get('product_id')}: "
                f"no promotion_link"
            )

            continue

        # Помилка одного товару не зупиняє імпорт інших.
        # atomic: якщо товар не вдалося обробити, його зміни відкочуються.
        try:

            with transaction.atomic():

                created = import_single_product(item, affiliate_link)

        except Exception as e:

            failed += 1

            print(
                f"IMPORT FAILED {item.get('product_id')}: "
                f"{type(e).__name__}: {e}"
            )

            continue

        if created:
            imported += 1
        else:
            updated += 1

    return {
        "found": found,
        "imported": imported,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
    }


def import_single_product(item, affiliate_link):
    """
    Створює або оновлює один товар.
    Повертає True, якщо товар новий.
    """
    product, created = Product.objects.get_or_create(
        aliexpress_id=str(item["product_id"]),
        defaults={
            "title": item["title"],
            "price": item["price"],
            "description": item["title"],
            "platform": "AliExpress",
            "affiliate_link": affiliate_link,
            "image_url": item["image"],
            "commission_rate": item["commission_rate"],
        }
    )

    if created:

        generate_initial_content(product)

    else:

        product.image_url = item["image"]
        product.commission_rate = item["commission_rate"]
        # Старі товари отримують партнерське посилання
        product.affiliate_link = affiliate_link

        product.save()

    # Automatically import AliExpress gallery
    if not ProductImage.objects.filter(
        product=product
    ).exists():

        try:
            # savepoint: помилка галереї не відкочує сам товар
            with transaction.atomic():
                image_count = import_product_images(product)

            print(
                f"PRODUCT {product.id}: "
                f"{image_count} gallery images imported"
                )

        except Exception as e:

            print(
                f"PRODUCT {product.id}: "
                f"GALLERY IMPORT ERROR: {e}"
            )

    return created

def test_product_detail(product_id):

    client = get_client()

    request = IopRequest(
        "aliexpress.affiliate.productdetail.get"
    )

    request.add_api_param(
        "product_ids",
        str(product_id)
    )

    request.add_api_param(
        "target_currency",
        "USD"
    )

    request.add_api_param(
        "target_language",
        "EN"
    )

    request.add_api_param(
        "country",
        "US"
    )

    response = client.execute(request)

    return response.body

def _describe_api_response(body, limit=500):
    """
    Коротко описує відповідь AliExpress для логу:
    error_response (код і повідомлення), якщо є, інакше — початок тіла.
    """
    if isinstance(body, dict) and "error_response" in body:
        body = body["error_response"]

    try:
        text = json.dumps(body, ensure_ascii=False, default=str)
    except Exception:
        text = repr(body)

    return text[:limit]


# AliExpress обмежує частоту запитів (ApiCallLimit, бан ~1 с).
GALLERY_RETRY_ATTEMPTS = 2
GALLERY_RETRY_DELAY = 1.5


def _api_error_code(body):
    """Код помилки AliExpress (напр. 'ApiCallLimit') або None."""
    if not isinstance(body, dict):
        return None

    error = body.get("error_response", body)

    if isinstance(error, dict):
        return error.get("code")

    return None


def fetch_product_detail_with_retry(product_id):
    """
    Деталі товару; при ApiCallLimit чекає й повторює запит
    (не більше GALLERY_RETRY_ATTEMPTS разів).
    """
    result = test_product_detail(product_id)

    for attempt in range(GALLERY_RETRY_ATTEMPTS):

        if _api_error_code(result) != "ApiCallLimit":
            break

        print(
            f"ALIEXPRESS RATE LIMIT (product {product_id}): "
            f"retry {attempt + 1}/{GALLERY_RETRY_ATTEMPTS} "
            f"in {GALLERY_RETRY_DELAY}s"
        )

        time.sleep(GALLERY_RETRY_DELAY)

        result = test_product_detail(product_id)

    return result


def import_product_images(product):

    result = fetch_product_detail_with_retry(
        product.aliexpress_id
    )

    try:

        images = (
            result
            ["aliexpress_affiliate_productdetail_get_response"]
            ["resp_result"]
            ["result"]
            ["products"]
            ["product"][0]
            ["product_small_image_urls"]
            ["string"]
        )

    except Exception as e:

        print(
            f"IMAGE IMPORT ERROR (product {product.aliexpress_id}): "
            f"{type(e).__name__}: {e}; "
            f"AliExpress response: {_describe_api_response(result)}"
        )

        return 0

    ProductImage.objects.filter(
        product=product
    ).delete()

    for order, image_url in enumerate(images):

        ProductImage.objects.create(
            product=product,
            image_url=image_url,
            order=order
        )

    return len(images)
