import os
from product_engine.models import Product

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

        else:

            updated += 1

            product.image_url = item["image"]
            product.commission_rate = item["commission_rate"]

            product.save()

    return {
        "found": found,
        "imported": imported,
        "updated": updated,
    }