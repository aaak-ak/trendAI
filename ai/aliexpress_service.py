import os
import re
import json
import time
from decimal import Decimal, InvalidOperation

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


def search_products(keyword, page=1, page_size=10, sort=None):
    """
    sort — порядок AliExpress, напр. "LAST_VOLUME_DESC"
    (найпродаваніші за останній час). Без sort — як раніше.
    """
    tracking_id = get_tracking_id()

    client = get_client()

    request = IopRequest("aliexpress.affiliate.product.query")

    request.add_api_param("tracking_id", tracking_id)
    request.add_api_param("keywords", keyword)
    request.add_api_param("page_no", str(page))
    request.add_api_param("page_size", str(page_size))
    request.add_api_param("target_currency", "USD")
    request.add_api_param("target_language", "EN")

    if sort:
        request.add_api_param("sort", sort)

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
                # Для відбору товарів в автоконвеєрі (можуть бути відсутні)
                "volume": item.get("lastest_volume"),
                "rating": item.get("evaluate_rate"),
                "discount": item.get("discount"),
            }
        )

    return result


def generate_initial_content(product):
    """
    AI-контент для щойно імпортованого товару + статус READY.
    Один запит до Claude на товар (generate_content_bundle).
    """
    create_content(product)

    product.workflow_status = "READY"
    product.save()


def create_content(product):
    """
    Новий Content для товару: один запит до Claude, без нього — шаблони.
    Content Hub, підписи й Telegram беруть найновіший запис, тож це
    й «перегенерація» (дія в адмінці товарів).
    """
    try:

        bundle = generate_content_bundle(
            product.title
        )

        telegram_post = bundle.get("telegram_post") or generate_telegram_post(
            product.title
        )

        return Content.objects.create(
            product=product,
            hook=bundle["hook"],
            problem_solution=bundle["description"],
            cta="Click the affiliate link to learn more.",
            tiktok_script=bundle["tiktok_script"],
            telegram_post=telegram_post,
            hashtags=" ".join(bundle["hashtags"]),
            video_hook=bundle.get("video_hook") or "",
            video_benefits="\n".join(bundle.get("video_benefits") or []),
        )

    except Exception as e:

        print(
            "AUTO CONTENT ERROR:",
            e
        )

        telegram_post = generate_telegram_post(
            product.title
        )

        return Content.objects.create(
            product=product,
            hook=f"🔥 {product.title}",
            problem_solution=product.title,
            cta="Check it out below",
            tiktok_script=f"Review this product: {product.title}",
            telegram_post=telegram_post,
            hashtags="#gadgets #deals #trendai",
        )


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


def _original_price(item):
    """
    Ціна до знижки як Decimal; None, якщо її немає
    або вона не більша за поточну (знижки немає).
    """
    try:
        original = Decimal(str(item.get("original_price")))
        price = Decimal(str(item.get("price")))

    except (InvalidOperation, TypeError, ValueError):
        return None

    if not original.is_finite() or original <= price:
        return None

    return original.quantize(Decimal("0.01"))


def import_single_product(item, affiliate_link):
    """
    Створює або оновлює один товар.
    Повертає True, якщо товар новий.
    """
    original_price = _original_price(item)

    product, created = Product.objects.get_or_create(
        aliexpress_id=str(item["product_id"]),
        defaults={
            "title": item["title"],
            "price": item["price"],
            "original_price": original_price,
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
        product.original_price = original_price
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


def _call_with_rate_limit_retry(func, *args, label=""):
    """
    Викликає запит до AliExpress; при ApiCallLimit чекає й повторює
    (не більше GALLERY_RETRY_ATTEMPTS разів).
    """
    result = func(*args)

    for attempt in range(GALLERY_RETRY_ATTEMPTS):

        if _api_error_code(result) != "ApiCallLimit":
            break

        print(
            f"ALIEXPRESS RATE LIMIT ({label}): "
            f"retry {attempt + 1}/{GALLERY_RETRY_ATTEMPTS} "
            f"in {GALLERY_RETRY_DELAY}s"
        )

        time.sleep(GALLERY_RETRY_DELAY)

        result = func(*args)

    return result


def fetch_product_detail_with_retry(product_id):
    """Деталі товару з повтором при ApiCallLimit."""
    return _call_with_rate_limit_retry(
        test_product_detail,
        product_id,
        label=f"product {product_id}",
    )


# --- Партнерські посилання для окремих каналів (TikTok тощо) ---

def request_promotion_link(source_url, tracking_id):
    client = get_client()

    request = IopRequest("aliexpress.affiliate.link.generate")

    request.add_api_param("promotion_link_type", "0")
    request.add_api_param("source_values", source_url)
    request.add_api_param("tracking_id", tracking_id)

    return client.execute(request).body


def generate_promotion_link(source_url, tracking_id):
    """
    Партнерське посилання на source_url з указаним Tracking ID.
    Повертає None, якщо AliExpress не дав посилання.
    """
    body = _call_with_rate_limit_retry(
        request_promotion_link,
        source_url,
        tracking_id,
        label=f"link {source_url}",
    )

    try:
        links = (
            body
            ["aliexpress_affiliate_link_generate_response"]
            ["resp_result"]
            ["result"]
            ["promotion_links"]
            ["promotion_link"]
        )

        link = links[0]["promotion_link"]

    except Exception as e:

        print(
            f"LINK GENERATE ERROR ({source_url}): "
            f"{type(e).__name__}: {e}; "
            f"AliExpress response: {_describe_api_response(body)}"
        )

        return None

    return link or None


def ensure_tiktok_link(product):
    """
    Створює посилання з Tracking ID для TikTok один раз і зберігає його.
    Помилки не ламають роботу: тоді «Buy» веде на звичайне посилання.
    """
    if product.tiktok_link:
        return product.tiktok_link

    tracking_id = getattr(settings, "ALIEXPRESS_TIKTOK_TRACKING_ID", None)

    if not product.aliexpress_id or not tracking_id:
        return None

    source_url = (
        f"https://www.aliexpress.com/item/{product.aliexpress_id}.html"
    )

    try:
        link = generate_promotion_link(source_url, tracking_id)

    except Exception as e:

        print(
            f"TIKTOK LINK ERROR (product {product.id}): "
            f"{type(e).__name__}: {e}"
        )

        return None

    if link:
        product.tiktok_link = link
        product.save(update_fields=["tiktok_link"])

    return link


def platform_tracking_id(platform):
    """
    Tracking ID платформи: з BIO_PLATFORMS, а для "site" (переходи
    з сайту без платформи) — ALIEXPRESS_SITE_TRACKING_ID. Інакше None.
    """
    if platform == "site":
        return getattr(settings, "ALIEXPRESS_SITE_TRACKING_ID", "") or None

    config = getattr(settings, "BIO_PLATFORMS", {}).get(platform) or {}

    return config.get("tracking_id") or None


def ensure_platform_link(product, platform):
    """
    Посилання з Tracking ID платформи (BIO_PLATFORMS або "site") —
    створюється при першому кліку і зберігається в PlatformLink.
    Помилки не ламають роботу: тоді «Buy» веде на звичайне посилання.
    """
    from product_engine.models import PlatformLink

    existing = (
        PlatformLink.objects.filter(product=product, platform=platform)
        .values_list("url", flat=True)
        .first()
    )

    if existing:
        return existing

    tracking_id = platform_tracking_id(platform)

    if not product.aliexpress_id or not tracking_id:
        return None

    source_url = (
        f"https://www.aliexpress.com/item/{product.aliexpress_id}.html"
    )

    try:
        link = generate_promotion_link(source_url, tracking_id)

    except Exception as e:

        print(
            f"PLATFORM LINK ERROR ({platform}, product {product.id}): "
            f"{type(e).__name__}: {e}"
        )

        return None

    if not link:
        return None

    # get_or_create — на випадок двох одночасних перших кліків
    saved, _ = PlatformLink.objects.get_or_create(
        product=product, platform=platform, defaults={"url": link}
    )

    return saved.url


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
