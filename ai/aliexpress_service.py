import os
import re
from ai.models import Content
from product_engine.models import (
    Product,
    ProductImage
)
from ai.services import (
    generate_description,
    generate_hook,
    generate_hashtags,
    generate_scripts,
    generate_telegram_post,
)
from iop.base import IopClient, IopRequest


ALIEXPRESS_APP_KEY = os.getenv("ALIEXPRESS_APP_KEY")
ALIEXPRESS_APP_SECRET = os.getenv("ALIEXPRESS_APP_SECRET")


def get_client():
    return IopClient(
        "https://api-sg.aliexpress.com/sync",
        ALIEXPRESS_APP_KEY,
        ALIEXPRESS_APP_SECRET,
    )


def search_products(keyword, page=1, page_size=10):
    client = get_client()

    request = IopRequest("aliexpress.affiliate.product.query")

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
                "commission_rate": item.get("commission_rate"),
            }
        )

    return result


def import_products(keyword, limit=10):

    products = search_products(
        keyword,
        page_size=limit
    )

    found = len(products)

    imported = 0

    updated = 0

    for item in products:

        product, created = Product.objects.get_or_create(
            aliexpress_id=str(item["product_id"]),
            defaults={
                "title": item["title"],
                "price": item["price"],
                "description": item["title"],
                "platform": "AliExpress",
                "affiliate_link": item["url"],
                "image_url": item["image"],
                "commission_rate": item["commission_rate"],
            }
        )

        if created:

            imported += 1

            try:

                description = generate_description(
                     product.title
                )

                hook = generate_hook(
                    product.title
                )

                hashtags = generate_hashtags(
                    product.title
                )

                tiktok_script = generate_scripts(
                    product.title
                )[0]

                telegram_post = generate_telegram_post(
                    product.title
                )

                Content.objects.create(
                    product=product,
                    hook=hook,
                    problem_solution=description,
                    cta="Click the affiliate link to learn more.",
                    tiktok_script=tiktok_script,
                    telegram_post=telegram_post,
                    hashtags=" ".join(hashtags),
                )

                product.workflow_status = "READY"
                product.save()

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

            else:

                updated += 1

                product.image_url = item["image"]
                product.commission_rate = item["commission_rate"]

                product.save()

            # Automatically import AliExpress gallery
            if not ProductImage.objects.filter(
                product=product
            ).exists():

                try:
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

            return {
                "found": found,
                "imported": imported,
                "updated": updated,
            }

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

def import_product_images(product):

    result = test_product_detail(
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
            "IMAGE IMPORT ERROR:",
            e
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
